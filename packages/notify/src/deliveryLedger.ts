/** Persistent delivery ledger — the missing half of Telegram dedupe.
 *
 *  The existing TelegramNotifier dedupe (telegram.ts) is an in-memory Map with a
 *  10-minute TTL: it dies on process restart and cannot span cron ticks, so a
 *  restarted worker could re-send the same daily report. This ledger is
 *  file-backed and keyed by DELIVERY DATE + content hash, so a duplicate
 *  delivery is refused regardless of which process or which hour attempts it.
 *
 *  Synchronous and small: one JSON file, read-modify-write, atomic via
 *  temp-file rename.
 */
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

export type DeliveryKind = "document" | "text";

export interface DeliveryRecord {
  /** Calendar date the delivery belongs to (YYYY-MM-DD). */
  date: string;
  kind: DeliveryKind;
  /** sha256 of the exact bytes (document) or UTF-8 text (text). */
  contentHash: string;
  /** File name for documents, or "text" for text deliveries. */
  subject: string;
  byteLength: number;
  telegramMessageId?: number;
  at: string;
}

interface LedgerFile {
  version: 1;
  records: DeliveryRecord[];
}

export const LEDGER_ENV = "ORACLE_DELIVERY_LEDGER_FILE";

export function ledgerPath(root: string): string {
  return process.env[LEDGER_ENV]?.trim() || join(root, ".tmp", "delivery_ledger.json");
}

export function hashContent(content: Buffer | string): string {
  return createHash("sha256").update(content).digest("hex");
}

export function readLedger(path: string): LedgerFile {
  try {
    const parsed = JSON.parse(readFileSync(path, "utf8")) as LedgerFile;
    if (Array.isArray(parsed.records)) return { version: 1, records: parsed.records };
  } catch {
    /* absent or corrupt — start fresh; a corrupt ledger must never block delivery */
  }
  return { version: 1, records: [] };
}

/** Stable dedupe key: date + kind + content hash. Deliberately excludes the
 *  file name, so a re-render with byte-identical content to a different
 *  filename is still recognised as the same delivery. */
export function ledgerKey(r: Pick<DeliveryRecord, "date" | "kind" | "contentHash">): string {
  return `${r.date}|${r.kind}|${r.contentHash}`;
}

export function findDelivery(
  path: string,
  rec: Pick<DeliveryRecord, "date" | "kind" | "contentHash">
): DeliveryRecord | undefined {
  const key = ledgerKey(rec);
  return readLedger(path).records.find((x) => ledgerKey(x) === key);
}

/** True when this exact content was already delivered for this date+kind.
 *  Never throws: an unreadable ledger returns false so delivery proceeds. */
export function alreadyDelivered(
  path: string,
  rec: Pick<DeliveryRecord, "date" | "kind" | "contentHash">
): boolean {
  try {
    return findDelivery(path, rec) !== undefined;
  } catch {
    return false;
  }
}

/** Record a successful delivery. Atomic write via temp + rename. */
export function recordDelivery(path: string, rec: DeliveryRecord): void {
  const ledger = readLedger(path);
  const key = ledgerKey(rec);
  const idx = ledger.records.findIndex((x) => ledgerKey(x) === key);
  if (idx >= 0) ledger.records[idx] = rec;
  else ledger.records.push(rec);
  mkdirSync(dirname(path), { recursive: true });
  const tmp = `${path}.tmp`;
  writeFileSync(tmp, JSON.stringify(ledger, null, 2), "utf8");
  renameSync(tmp, path);
}

/** Date-scoped cleanup so the ledger cannot grow without bound. */
export function pruneLedger(path: string, keepDates: string[]): void {
  const ledger = readLedger(path);
  const keep = new Set(keepDates);
  const next = ledger.records.filter((r) => keep.has(r.date));
  if (next.length === ledger.records.length) return;
  mkdirSync(dirname(path), { recursive: true });
  const tmp = `${path}.tmp`;
  writeFileSync(tmp, JSON.stringify({ version: 1, records: next }, null, 2), "utf8");
  renameSync(tmp, path);
}
