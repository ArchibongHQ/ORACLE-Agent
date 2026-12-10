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

/** `board2` = the second daily HTML board (story-to-market selections, owner 2026-11-29): date-scoped and write-once
 *  like `document`, but a separate slot so it never blocks or replaces the canonical board.
 *  `board3` = the evening results & settlement board (owner 2026-12-05), same rules, its own slot. */
export type DeliveryKind = "document" | "text" | "notice" | "board2" | "board3";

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
  /** [2026-10-21 owner ruling #3] Why a SECOND document was sent for a date. */
  reason?: string;
  /** The replaced document's hash, when this record is a re-delivery. */
  redeliveredFrom?: string;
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

/** True when this exact content was already delivered for this date+kind. */
export function alreadyDelivered(
  path: string,
  rec: Pick<DeliveryRecord, "date" | "kind" | "contentHash">
): boolean {
  return findDelivery(path, rec) !== undefined;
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

// ── write-once guard for delivered days (owner ruling 2026-10-21 #3) ──────────
//
// The hash dedupe above only refuses the SAME bytes. On 2026-10-21 a second
// render of the same date (164 KB @ 10:34, 513 KB @ 16:49) sailed through and
// the owner got two boards for one day with no record of why. A date is now
// write-once by default: a second document needs BOTH the force flag and a
// written reason, and the reason is stored in the ledger so the audit can
// answer "who re-sent this, and why" a month later.

/** Shortest reason the guard will accept. A reason is a sentence, not a keypress. */
export const REDELIVERY_REASON_MIN_CHARS = 12;

export interface RedeliveryRequest {
  date: string;
  kind: DeliveryKind;
  contentHash: string;
  /** `--force-redeliver`: the operator's explicit override. */
  force?: boolean;
  /** `--redeliver-reason "..."`: stored in the ledger with the delivery. */
  reason?: string | null;
}

export type RedeliveryVerdict =
  | { allowed: true; first: true }
  | { allowed: true; first: false; reason: string; replaces: DeliveryRecord }
  | { allowed: false; why: string; prior: DeliveryRecord };

/** The documents already delivered for a date+kind, oldest first. */
export function deliveriesForDate(
  records: DeliveryRecord[],
  date: string,
  kind: DeliveryKind = "document"
): DeliveryRecord[] {
  return records.filter((r) => r.date === date && r.kind === kind);
}

/** Is this reason usable? Trimmed, and a real sentence rather than a stub. */
export function redeliveryReasonOk(reason: string | null | undefined): reason is string {
  return typeof reason === "string" && reason.trim().length >= REDELIVERY_REASON_MIN_CHARS;
}

/** Should this document be sent? Pure: the caller supplies the ledger records. */
export function redeliveryGate(
  records: DeliveryRecord[],
  req: RedeliveryRequest
): RedeliveryVerdict {
  const prior = deliveriesForDate(records, req.date, req.kind);
  if (prior.length === 0) return { allowed: true, first: true };
  const latest = prior[prior.length - 1] as DeliveryRecord;
  const identical = prior.find((r) => r.contentHash === req.contentHash);
  const forced = req.force === true;
  const reason = redeliveryReasonOk(req.reason) ? req.reason.trim() : null;

  if (!forced) {
    return {
      allowed: false,
      prior: latest,
      why: identical
        ? `identical document already delivered for ${req.date} at ${identical.at}`
        : `a second document for ${req.date} needs --force-redeliver and --redeliver-reason "why" (already delivered: ${latest.subject} at ${latest.at})`,
    };
  }
  if (!reason) {
    return {
      allowed: false,
      prior: latest,
      why: `--force-redeliver needs --redeliver-reason "why" (at least ${REDELIVERY_REASON_MIN_CHARS} characters); nothing was sent`,
    };
  }
  return { allowed: true, first: false, reason, replaces: latest };
}
