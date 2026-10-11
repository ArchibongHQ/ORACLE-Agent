/** [2026-10-04] The empty-slate clobber guard, moved here so it guards the ONE
 * writer of `.tmp/top39_final_{date}.json`.
 *
 * HISTORY (2026-08-21, live incident). A later re-run of the batch — the
 * back-online trigger before the heartbeat fix, or a manual re-run — can
 * legitimately produce 0 viable candidates: every fixture has kicked off by then,
 * or the sidecar went stale. Overwriting the morning's good slate with that empty
 * result destroyed the day's real board AND made the re-sent dashboard empty.
 * Confirmed live: the 12:29 run wrote "0 selected of 0 viable" over the 11:51
 * run's 39. Rule: if a previous run today already produced selections and this
 * run produced none, keep the previous file.
 *
 * WHY IT MOVED. The guard used to live in `apps/worker/src/oracleBetCandidates.ts`
 * and was called only there — protecting the BATCH's write. But the batch's write
 * was always overwritten moments later in the same run by `runTop39Pipeline`, so
 * the guard protected a file that no longer existed by the time anyone read it,
 * and the pipeline's own write had NO protection at all. Two writers, one path,
 * one guard attached to the wrong one. With the batch retired as a writer (see
 * `oracleBetCandidates.deliverOracleBetCandidates`), the guard belongs on the
 * pipeline's write, which is the one that survives.
 *
 * It is here rather than in the worker because `packages/runtime` cannot import
 * from `apps/worker`, and the pipeline is the caller that needs it.
 */

import { readFileSync, renameSync, writeFileSync } from "node:fs";

/** Count of selected candidates in a top39_final JSON file, or -1 when the file
 *  is missing, unreadable, or not the expected shape. -1 means "unknown", which
 *  is deliberately NOT 0: an unreadable previous file must not be mistaken for
 *  an empty one and trigger a pointless restore. */
export function countSelectedRows(path: string): number {
  try {
    const data = JSON.parse(readFileSync(path, "utf8")) as {
      selected?: unknown;
      selectedTop39?: unknown;
      candidates?: unknown;
    };
    const n = Array.isArray(data.selected)
      ? data.selected.length
      : Array.isArray(data.selectedTop39)
        ? data.selectedTop39.length
        : Array.isArray(data.candidates)
          ? data.candidates.length
          : -1;
    return n;
  } catch {
    return -1;
  }
}

/** [2026-10-07] The KEPT board's rows, for the metadata refresh on preserve.
 *  The clobber guard restores the earlier run's file byte-for-byte, so the rows
 *  are correct but the file's `delivery.caption` / `slipPolicy` are whatever
 *  code ran when that board was first produced — a later kind (Phase-6 `lean`)
 *  or wording fix never reaches it. The pipeline rebuilds those two blocks from
 *  THESE rows with current code and re-writes them alongside the untouched rows.
 *  Null when the file is unreadable or carries no rows. */
export function readPreservedBoardRows(path: string): Array<Record<string, unknown>> | null {
  try {
    const data = JSON.parse(readFileSync(path, "utf8")) as {
      selectedTop39?: unknown;
      top39?: unknown;
      selected?: unknown;
    };
    for (const list of [data.selectedTop39, data.top39, data.selected]) {
      if (Array.isArray(list) && list.length > 0) {
        return list as Array<Record<string, unknown>>;
      }
    }
    return null;
  } catch {
    return null;
  }
}

/** Preserve a previously-good slate against an empty re-run.
 *
 *  Returns true when the incoming (empty) output was written, false when the
 *  previous good slate was restored instead. Only the empty-over-good case is
 *  intercepted: a non-empty run always replaces the file, because a better slate
 *  for the same date is the intended behaviour and must not be blocked by an
 *  earlier one.
 *
 *  `writeEmpty` is injected rather than hard-coded so the decision is testable
 *  without touching the filesystem twice, and so the caller keeps ownership of
 *  how it serialises its payload. */
export function shouldPreservePreviousSlate(
  jsonPath: string,
  nextRowCount: number,
  previousRowCount: number
): boolean {
  return nextRowCount === 0 && previousRowCount > 0;
}

/** Backup path used when an empty run is about to overwrite a good slate. */
export function slateBackupPath(jsonPath: string): string {
  return `${jsonPath}.prev`;
}

/** Restore the `.prev` backup over the slate, if one exists and is good.
 *  Returns true when a restore happened. */
export function restoreSlateBackup(jsonPath: string): boolean {
  const backup = slateBackupPath(jsonPath);
  if (countSelectedRows(backup) <= 0) return false;
  renameSync(backup, jsonPath);
  return true;
}

/** Write the slate, refusing to clobber a good one with an empty run.
 *
 *  `serialize` produces the file text. The good slate is copied to `<path>.prev`
 *  before an empty write, so the restore below has something to put back; the
 *  backup is written unconditionally (cheap, and it is what the 2026-08-21 fix
 *  did) so a crash between the two steps still leaves a recoverable copy. */
export function writeSlateGuarded(
  jsonPath: string,
  serialize: () => string,
  nextRowCount: number
): { written: boolean; preserved: boolean } {
  const previous = countSelectedRows(jsonPath);
  if (previous > 0) {
    try {
      writeFileSync(slateBackupPath(jsonPath), readFileSync(jsonPath, "utf8"), "utf8");
    } catch {
      /* nothing to back up */
    }
  }
  if (shouldPreservePreviousSlate(jsonPath, nextRowCount, previous)) {
    if (restoreSlateBackup(jsonPath)) {
      return { written: false, preserved: true };
    }
  }
  writeFileSync(jsonPath, serialize(), "utf8");
  return { written: true, preserved: false };
}

/** The `delivery.caption` the PRESERVED slate carries from the run that
 *  produced it, or null when absent/unreadable. */
export function readPreservedCaption(path: string): string | null {
  try {
    const data = JSON.parse(readFileSync(path, "utf8")) as { delivery?: { caption?: unknown } };
    const c = data.delivery?.caption;
    return typeof c === "string" && c.trim().length > 0 ? c : null;
  } catch {
    return null;
  }
}

/** The summary numbers a run returns about its board, as read back from the
 *  PRESERVED file. When the guard keeps an earlier board the in-memory run is
 *  empty, so slip codes / pick counts taken from it would describe a board that
 *  was never delivered (0 picks, zero slips). */
export interface PreservedBoardSummary {
  selectedCount: number;
  viableCount: number | null;
  slipCodes: Array<{
    kind: string;
    label: string;
    legs: number;
    combinedOdds: number;
    hitProbModel: number;
    hitProbFair: number | null;
    evModel: number;
  }>;
}

/** Read slip codes + counts from the preserved slate. The earlier run's second
 *  write put the final policy at `delivery.slipPolicy`; a file that only got the
 *  first write carries it at top-level `slipPolicy`. Null when unreadable. */
export function readPreservedBoardSummary(path: string): PreservedBoardSummary | null {
  try {
    const data = JSON.parse(readFileSync(path, "utf8")) as {
      fixtureCount?: unknown;
      viableCount?: unknown;
      slipPolicy?: { codes?: unknown };
      delivery?: { slipPolicy?: { codes?: unknown } };
    };
    const rows = countSelectedRows(path);
    if (rows < 0) return null;
    const rawCodes = data.delivery?.slipPolicy?.codes ?? data.slipPolicy?.codes;
    const num = (v: unknown, d: number): number =>
      typeof v === "number" && Number.isFinite(v) ? v : d;
    const slipCodes = (Array.isArray(rawCodes) ? rawCodes : []).map(
      (c: Record<string, unknown>) => ({
        kind: String(c.kind ?? ""),
        label: String(c.label ?? ""),
        legs: Array.isArray(c.legs) ? c.legs.length : 0,
        combinedOdds: num(c.combinedOdds, 0),
        hitProbModel: num(c.hitProbModel, 0),
        hitProbFair:
          typeof c.hitProbFair === "number" && Number.isFinite(c.hitProbFair)
            ? c.hitProbFair
            : null,
        evModel: num(c.evModel, 0),
      })
    );
    return {
      selectedCount: num(data.fixtureCount, rows),
      viableCount: typeof data.viableCount === "number" ? data.viableCount : null,
      slipCodes,
    };
  } catch {
    return null;
  }
}

/** Caption for a run whose empty result was refused by the guard. The delivered
 *  HTML shows the preserved board, so the message must describe THAT board —
 *  never the empty run's NO-BET card, which would contradict the attachment.
 *  Reuses the earlier run's caption (which carries its picks and slips) and
 *  states plainly that this re-run found nothing new. */
export function preservedBoardCaption(date: string, priorCaption: string | null): string {
  const note = `Board preserved (${date}): a later re-run produced 0 rows, so the earlier board is kept.`;
  return priorCaption ? `${note}\n\n${priorCaption}` : note;
}
