import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  alreadyDelivered,
  type DeliveryRecord,
  findDelivery,
  hashContent,
  ledgerKey,
  pruneLedger,
  readLedger,
  recordDelivery,
  redeliveryGate,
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
    expect(alreadyDelivered(ledger, rec({ contentHash: hashContent("<html>same!</html>") }))).toBe(
      false
    );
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

/** [2026-10-21 owner ruling #3] A date is write-once. The hash dedupe only
 *  refused the SAME bytes, so on 2026-10-21 a second render of the same day
 *  (164 KB then 513 KB) shipped silently. A second document now needs BOTH the
 *  force flag AND a written reason, and the reason is stored with the record. */
describe("redeliveryGate — write-once delivered days", () => {
  const first = rec({ contentHash: hashContent("<html>board 10:34</html>") });
  const second = rec({ contentHash: hashContent("<html>board 16:49</html>") });
  const WHY = "corrected board after the evidence engine came back";

  it("allows the first document of a date", () => {
    expect(
      redeliveryGate([], { date: first.date, kind: "document", contentHash: first.contentHash })
    ).toEqual({ allowed: true, first: true });
  });

  it("refuses a second document with no override, naming the prior delivery", () => {
    const v = redeliveryGate([first], {
      date: second.date,
      kind: "document",
      contentHash: second.contentHash,
    });
    expect(v.allowed).toBe(false);
    if (!v.allowed) {
      expect(v.why).toContain("--force-redeliver");
      expect(v.why).toContain("--redeliver-reason");
      expect(v.why).toContain(first.subject);
      expect(v.prior.contentHash).toBe(first.contentHash);
    }
  });

  it("refuses the SAME bytes once they are recorded", () => {
    const v = redeliveryGate([first], {
      date: first.date,
      kind: "document",
      contentHash: first.contentHash,
    });
    expect(v.allowed).toBe(false);
    if (!v.allowed) expect(v.why).toContain("identical document already delivered");
  });

  it("refuses a forced re-delivery that carries no reason", () => {
    const v = redeliveryGate([first], {
      date: second.date,
      kind: "document",
      contentHash: second.contentHash,
      force: true,
    });
    expect(v.allowed).toBe(false);
    if (!v.allowed) expect(v.why).toContain("needs --redeliver-reason");
  });

  it("refuses a stub reason — a reason is a sentence, not a keypress", () => {
    for (const reason of ["", "   ", "fix", "oops"]) {
      const v = redeliveryGate([first], {
        date: second.date,
        kind: "document",
        contentHash: second.contentHash,
        force: true,
        reason,
      });
      expect(v.allowed).toBe(false);
    }
  });

  it("allows a forced re-delivery with a reason, and says what it replaces", () => {
    const v = redeliveryGate([first], {
      date: second.date,
      kind: "document",
      contentHash: second.contentHash,
      force: true,
      reason: WHY,
    });
    expect(v).toEqual({ allowed: true, first: false, reason: WHY, replaces: first });
  });

  it("is per date: yesterday's delivery never blocks today's", () => {
    const yesterday = rec({ date: "2026-10-20" });
    expect(
      redeliveryGate([yesterday], {
        date: second.date,
        kind: "document",
        contentHash: second.contentHash,
      })
    ).toEqual({ allowed: true, first: true });
  });

  it("records the reason and the replaced hash through recordDelivery", () => {
    recordDelivery(ledger, first);
    recordDelivery(ledger, { ...second, reason: WHY, redeliveredFrom: first.contentHash });
    const latest = readLedger(ledger).records.find((r) => r.contentHash === second.contentHash);
    expect(latest?.reason).toBe(WHY);
    expect(latest?.redeliveredFrom).toBe(first.contentHash);
  });
});
